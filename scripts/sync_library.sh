#!/usr/bin/env bash
# Syncs the local library/ folder to the Pi's sleepcast library over rsync+ssh.
# Host aliases (rpz-cable, rpz-wifi) come from ~/.ssh/config.
#
# Usage:
#   scripts/sync_library.sh [host] [--dry-run] [--delete]
#
#   host       ssh alias to sync to (default: rpz-cable)
#   --dry-run  show what would be transferred without copying anything
#   --delete   also remove files on the Pi that no longer exist locally

set -euo pipefail

HOST="rpz-cable"
RSYNC_ARGS=(-avz --progress)

for arg in "$@"; do
    case "$arg" in
        --dry-run) RSYNC_ARGS+=(--dry-run) ;;
        --delete) RSYNC_ARGS+=(--delete) ;;
        -*) echo "Unknown flag: $arg" >&2; exit 1 ;;
        *) HOST="$arg" ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_LIBRARY="$SCRIPT_DIR/../library/"
REMOTE_LIBRARY="sleepcast/library/"

ssh "$HOST" "mkdir -p $REMOTE_LIBRARY"

echo "Syncing $LOCAL_LIBRARY -> $HOST:$REMOTE_LIBRARY"
rsync "${RSYNC_ARGS[@]}" "$LOCAL_LIBRARY" "$HOST:$REMOTE_LIBRARY"
